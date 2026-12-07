/**
 * ORW-1312 (TC-5.2): the word check of a houseguest's statement about their own life against their PUBLIC card. Pure and deterministic.
 *
 * The input type carries public facets only (hometown, job, age, public biography), so nothing hidden can decide, or be inferred from, a refusal. The result is the
 * name of the card field and never a value. It looks for contradictions, not differences: it speaks only on a plain first-person claim naming a place or job the
 * engine knows, or an age. Anything it cannot read passes.
 */
import { WORLD_PLACES } from "./data/worldPlaces";
import { LEGACY_HOMETOWNS } from "./data/hometowns";
import { JOB_INDEX } from "./data/worldJobs";

export interface PublicLifeCard {
  readonly hometown?: string | undefined;
  readonly vocation?: string | undefined;
  readonly age?: number | undefined;
  readonly biography?: string | undefined;
}
export type CardField = "hometown" | "vocation" | "age";

const STATES: Readonly<Record<string, string>> = Object.fromEntries(
  ("AL:Alabama,AK:Alaska,AZ:Arizona,AR:Arkansas,CA:California,CO:Colorado,CT:Connecticut,DE:Delaware,DC:District of Columbia,FL:Florida,GA:Georgia,HI:Hawaii,ID:Idaho,IL:Illinois," +
  "IN:Indiana,IA:Iowa,KS:Kansas,KY:Kentucky,LA:Louisiana,ME:Maine,MD:Maryland,MA:Massachusetts,MI:Michigan,MN:Minnesota,MS:Mississippi,MO:Missouri,MT:Montana,NE:Nebraska,NV:Nevada," +
  "NH:New Hampshire,NJ:New Jersey,NM:New Mexico,NY:New York,NC:North Carolina,ND:North Dakota,OH:Ohio,OK:Oklahoma,OR:Oregon,PA:Pennsylvania,RI:Rhode Island,SC:South Carolina," +
  "SD:South Dakota,TN:Tennessee,TX:Texas,UT:Utah,VT:Vermont,VA:Virginia,WA:Washington,WV:West Virginia,WI:Wisconsin,WY:Wyoming").split(",").map((p) => p.split(":") as [string, string]),
);

const cityOf = (hometown: string): string => hometown.split(",")[0]!.replace(/^outside\s+/i, "").trim().toLowerCase();
let places: Set<string> | undefined;
let bigPlaces: Set<string> | undefined;
function knownPlaces(): Set<string> {
  if (!places) {
    places = new Set([...WORLD_PLACES.map((p) => cityOf(p.city)), ...LEGACY_HOMETOWNS.map((h) => cityOf(h.city)), ...Object.values(STATES).map((s) => s.toLowerCase())]);
    bigPlaces = new Set(WORLD_PLACES.filter((p) => p.size === "big-city" && p.kind === "incorporated").map((p) => `${cityOf(p.city)}|${p.state}`));
  }
  return places;
}

/** A first-person claim of origin; the group is where the place phrase starts. "near" and "outside" are never contradictions, so only "in" and "from" are read. */
const ORIGIN_RE = /\b(?:grew up|born and raised|was raised|raised(?=\s+in\b)|back home|my hometown(?: is|'s)?|(?:i am|i'm|i come) from)\b([^.;!?]{0,60})/gi;
/** Someone else's story: "my mom grew up in ...". */
const OTHERS_RE = /\b(?:my|his|her|their)\s+(?!hometown)[a-z-]+(?:\s+[A-Z][a-z]+)?\s*(?:,\s*)?(?:was\s+|who\s+)?$/i;
const PLACE_RE = /^(?:[^A-Z]*?\b(?:in|from|is)\s+|\s*,?\s*)((?:[A-Z][A-Za-z.'-]*)(?:\s+[A-Z][A-Za-z.'-]*){0,3})/;

function placeContradicts(text: string, card: PublicLifeCard): boolean {
  const home = card.hometown;
  if (!home) return false;
  const [, tail = ""] = home.split(/,(.*)/s);
  const state = tail.trim();
  const mine = new Set([cityOf(home), state.toLowerCase(), (STATES[state] ?? "").toLowerCase()]);
  const known = knownPlaces();
  for (const m of text.matchAll(ORIGIN_RE)) {
    if (OTHERS_RE.test(text.slice(0, m.index))) continue;
    const after = m[1] ?? "";
    if (/\b(near|outside|around)\b/i.test(after)) continue;
    const found = PLACE_RE.exec(after)?.[1];
    if (!found) continue;
    const words = found.replace(/'s$/, "").split(/\s+/);
    // The longest known place at the start of the capitalised run ("Duluth Minnesota" is "Duluth").
    let claimed: string | undefined;
    for (let n = words.length; n > 0 && claimed === undefined; n--) {
      const c = words.slice(0, n).join(" ").replace(/[.']+$/, "").toLowerCase();
      if (known.has(c)) claimed = c;
    }
    if (claimed === undefined || mine.has(claimed)) continue;
    if (bigPlaces!.has(`${claimed}|${state}`)) continue; // the nearest big city of their own state is how people say it
    if (card.biography?.toLowerCase().includes(claimed)) continue;
    return true;
  }
  return false;
}

const JOB_RE = /\b(?:i work as|i'm|i am|my job is|my job as)\s+(?:a|an)\s+([a-z][a-z' -]{2,50})/gi;
/** A side line or a manner of speaking, not the job on the card. */
const SIDE_RE = /\b(also|too|weekends?|part[- ]time|on the side|at heart|side gig)\b/i;

function jobContradicts(text: string, card: PublicLifeCard): boolean {
  const job = card.vocation?.toLowerCase();
  if (!job || SIDE_RE.test(text)) return false;
  for (const m of text.matchAll(JOB_RE)) {
    const words = m[1]!.toLowerCase().split(/\s+/);
    for (let n = Math.min(words.length, 4); n > 0; n--) {
      const claimed = words.slice(0, n).join(" ");
      if (!JOB_INDEX.has(claimed)) continue;
      const related = claimed.split(/[ -]/).some((w) => w.length > 3 && job.includes(w)) || job.includes(claimed);
      if (!related && !card.biography?.toLowerCase().includes(claimed)) return true;
      break;
    }
  }
  return false;
}

const UNITS = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine"];
const AGE_WORDS = new Map<string, number>([["eighteen", 18], ["nineteen", 19],
  ...["twenty", "thirty", "forty", "fifty", "sixty", "seventy"].flatMap((t, i) => [[t, (i + 2) * 10], ...UNITS.map((u, j) => [`${t}-${u}`, (i + 2) * 10 + j + 1])] as Array<[string, number]>)]);
const AGE_RE = /\b(?:i'm|i am)\s+(\d{2}|[a-z]+(?:-[a-z]+)?)(\s+years?\s+old|(?=\s*(?:[,.;!?]|$)))/gi;

function ageContradicts(text: string, card: PublicLifeCard): boolean {
  if (!card.age) return false;
  for (const m of text.matchAll(AGE_RE)) {
    const n = /^\d+$/.test(m[1]!) ? Number(m[1]) : AGE_WORDS.get(m[1]!.toLowerCase());
    if (n !== undefined && n >= 18 && n !== card.age) return true;
  }
  return false;
}

/** The card field this statement contradicts, or undefined when it fits (or cannot be read). */
export function checkCardClaim(statement: string, card: PublicLifeCard): CardField | undefined {
  const text = statement.replace(/’/g, "'");
  if (placeContradicts(text, card)) return "hometown";
  if (jobContradicts(text, card)) return "vocation";
  if (ageContradicts(text, card)) return "age";
  return undefined;
}
