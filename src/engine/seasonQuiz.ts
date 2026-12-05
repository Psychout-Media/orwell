
/**
 * ORW-642 (Ryne 2026-11-17, "those sound really fun"): a quiz competition asks questions from THIS season's own PUBLIC record (who held the HOH, who was nominated, who held the veto, whether it was used,
 * who went home, in which week), so the questions are true by construction and there is no short list to run out of: every completed week adds facts. Pure: reads only the public per-week digests
 * (built from public ceremony facts, spec 0133); no rng, no hidden state, no Vault; the answer is a houseguest id the narration layer names like any other.
 */
/** The public week line this reads (the shape of `WeekDigest`, restated here so this module imports nothing from the season loop: no import cycle). */
export interface QuizDigest { week: number; hoh: string | null; nominees: readonly string[]; vetoHolder: string | null; vetoUsed: boolean; evictee: string | null }
export interface QuizFact { question: string; answer: string }

/** Every question the completed weeks (before `currentWeek`) can ask, oldest week first. Houseguest answers are ids. */
export function seasonQuizFacts(digests: readonly QuizDigest[] | undefined, currentWeek: number): QuizFact[] {
  const out: QuizFact[] = [];
  for (const d of digests ?? []) {
    if (d.week >= currentWeek) continue; // only weeks that are over: a quiz never asks about the live week
    if (d.hoh) out.push({ question: `Who was Head of Household in week ${d.week}?`, answer: d.hoh });
    if (d.vetoHolder) out.push({ question: `Who held the veto in week ${d.week}?`, answer: d.vetoHolder });
    if (d.hoh) out.push({ question: `Did the veto get used in week ${d.week}?`, answer: d.vetoUsed ? "yes" : "no" });
    if (d.evictee) out.push({ question: `Who went home in week ${d.week}?`, answer: d.evictee });
    if (d.nominees.length === 2) out.push({ question: `Who was nominated alongside ${d.nominees[0]} in week ${d.week}?`, answer: d.nominees[1]! });
  }
  return out;
}

/** The fact a round of this comp asks: stable for the comp's own week and round, so a re-read says the same thing. */
export function quizFactForRound(facts: readonly QuizFact[], week: number, round: number): QuizFact | undefined {
  if (facts.length === 0) return undefined;
  return facts[(week * 7 + round * 3) % facts.length];
}

/** The sentence a quiz round's drop carries: the question that sank them and its true answer. */
export function quizLine(f: QuizFact): string {
  return `. The question was: ${f.question} The answer: ${f.answer}`;
}
