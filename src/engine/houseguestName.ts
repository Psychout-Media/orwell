/** ORW-1300 (TC-3.12): the one name helper kept from the deleted player-word move parser. A name phrase the turn's reading or the engine already holds is matched to a candidate here. */
/** Match a name phrase to ONE of the candidates by full name or first name (case/diacritic-insensitive); null when none or ambiguous. */
export function matchHouseguestName<T extends { name: string }>(phrase: string, candidates: readonly T[]): T | null {
  const norm = (x: string) => x.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/['\u2019]+/g, "").replace(/[^a-z0-9 -]+/g, " ").replace(/\s+/g, " ").trim();
  const q = norm(phrase);
  if (q === "") return null;
  const hits = candidates.filter((c) => { const n = norm(c.name); return n === q || n.split(" ")[0] === q; });
  return hits.length === 1 ? hits[0]! : null;
}
