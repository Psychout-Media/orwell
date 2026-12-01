/**
 * ORW-1336 / ORW-1335: who the player's line is aimed at, and who it is ABOUT. Pure, no I/O, no rng.
 *
 * The narrator was handed everyone in the room and one room-wide rule (ORW-1227), and nothing saying who a line was for, so a
 * question to ONE houseguest in a full kitchen came back as a panel of 4-7 speakers, and "what list is X on?" was answered about
 * the player. This reads the player's own words (never the narration) against the engine's roster:
 *  - `one`: a line to one houseguest (named as the one spoken to, or the unambiguous "you" of a two-person exchange: the
 *    private-talk partner, the only houseguest in the room, or the one houseguest the last reply showed speaking);
 *  - `group`: a line to several named houseguests, or "you two";
 *  - `room`: a line to the whole room ("everyone", "you all", "guys");
 *  - `about`: houseguests the line asks ABOUT (their list, bed, deal, doings), whoever it is aimed at.
 * Unsure => no addressee (the narrator keeps its old latitude). Names only leave this module.
 */

export interface AddressPerson { id: string; name: string }

export interface PlayerAddress {
  kind: "one" | "group" | "room" | "none";
  /** Who the line is aimed at (`one`: exactly one; `group`: two or more; otherwise empty). */
  to: AddressPerson[];
  /** Who the line asks about (never one of `to`). */
  about: AddressPerson[];
  /** How `to` was read (diagnostics and tests). */
  via?: "name" | "private-talk" | "only-one" | "last-speaker" | "pair" | "names";
}

export interface AddressInput {
  /** The player's own message this turn. */
  text: string;
  /** The awake houseguests in the player's room, in earshot. */
  present: readonly AddressPerson[];
  /** Every living houseguest (a question can be about someone who is not in the room). Defaults to `present`. */
  house?: readonly AddressPerson[];
  /** The private-talk partner, when the engine holds one. */
  privateTalkWith?: AddressPerson;
  /** The story's previous reply (to find the one houseguest who spoke last). */
  previousReply?: string;
}

const fold = (x: string): string => x.normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[‘’]/g, "'").toLowerCase();
const esc = (x: string): string => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const formsOf = (name: string): string[] => [...new Set([name, name.split(/\s+/)[0] ?? ""].map((n) => fold(n).trim()).filter((n) => n.length >= 2))];

const PAIR = /\b(?:you\s+two|you\s+both|both\s+of\s+you|the\s+two\s+of\s+you|you\s+2)\b/;
const WHOLE_ROOM = /\b(?:everyone|everybody|all\s+of\s+you|you\s+all|y'all|ya'll|you\s+guys|guys|folks|the\s+group|anyone|anybody)\b/;
const SECOND_PERSON = /\b(?:you|your|yours|you're|youre|you've|you'll|you'd|yourself|u|ur)\b/;
const SPEECH_VERB = "(?:says|said|asks|asked|whispers|whispered|replies|replied|murmurs|murmured|mutters|muttered|tells|told|answers|answered|adds|added|wonders|wondered|snaps|snapped|offers|offered|admits|admitted|demands|demanded|suggests|suggested|calls out|called out)";

// A name in a SUBJECT slot: the line talks about this person. Before: "about X", "is X on", "does X", "where's X", "X's".
const ABOUT_BEFORE = /(?:\babout|\bregarding|\bis|\bwas|\bare|\bdoes|\bdid|\bhas|\bhad|\bwill|\bwould|\bcould|\bshould|\bcan|\bwhere's|\bwhere\s+is|\bwho's|\bwhat's|\bwith|\bfor|\bagainst|\bon|\bof|\bthink\s+of|\btrust|\bnominate|\bnominating|\bevict|\bevicting|\bvote\s+out|\btarget|\btargeting|\bbackdoor|\bsave|\bsaving|\bkeep|\bkeeping|\bput\s+up|\blike|\bliked)\s+$/;
const ABOUT_AFTER = /^(?:'s\b|'s$|s'|\s+(?:is|was|isn't|wasn't|has|had|hasn't|does|did|doesn't|didn't|said|says|thinks|thought|wants|wanted|will|would|won't|should|could|can|can't|might|on|in|at|gonna|going|told|tells|knows|knew|likes|liked|voted|votes|really|ever|still|actually|been)\b)/;
// A name in the VOCATIVE slot: the line is spoken to this person. "Dana, ...", "..., Dana?", "hey Dana", "I ask Dana".
const VOC_BEFORE = /(?:^|[.!?;:,]\s*|\b(?:hey|hi|hello|yo|oi|so|ok|okay|well|listen|look|and|but)\s+|\b(?:to|ask|asks|asking|asked|tell|tells|telling|told|at|toward|towards|turn\s+to|look\s+at|nudge|nudges|whisper\s+to|call|calls)\s+)$/;
const VOC_AFTER = /^(?:\s*[,!?.;:]|\s*$|\s+(?:what|why|how|who|where|when|do|did|can|could|would|will|are|were|have|you|your|tell|come|let|listen|look|please|quick|real|be|give|help|wanna|want|got|i|i'm|we|we're|honestly|seriously)\b)/;

const STRONG_VOC_BEFORE = /\b(?:hey|hi|hello|yo|oi|ask|asks|asking|tell|tells|telling|turn\s+to|turns\s+to|talk\s+to|talks\s+to|whisper\s+to|whispers\s+to|look\s+at|looks\s+at|nudge|nudges|pull|pulls)\s+$/;

type Slot = "voc" | "about" | "plain";

function slotsOf(t: string, p: AddressPerson): Slot[] {
  const out: Slot[] = [];
  for (const f of formsOf(p.name)) {
    const re = new RegExp("(?<![a-z0-9])" + esc(f) + "(?![a-z0-9])", "g");
    for (let m = re.exec(t); m; m = re.exec(t)) {
      const before = t.slice(0, m.index);
      const after = t.slice(m.index + f.length);
      // "Dana, is Kai on your list?": the comma or the end makes Dana the one spoken to; a subject word around Kai makes Kai the subject.
      if (/,\s*$/.test(before) && /^\s*[!?.]*\s*$/.test(after)) out.push("voc"); // "what do you think, Dana?"
      else if (/^\s*$/.test(before)) out.push(ABOUT_AFTER.test(after) ? "about" : "voc"); // "Dana, ..." / "Dana what's up" vs "Kai's bed ..."
      else if (/^\s*,/.test(after) && !ABOUT_BEFORE.test(before)) out.push("voc"); // "hey Dana, ..."
      else if (STRONG_VOC_BEFORE.test(before)) out.push("voc"); // "hey Dana can you ...", "I ask Dana if ..."
      else if (ABOUT_AFTER.test(after) || ABOUT_BEFORE.test(before)) out.push("about");
      else if (VOC_BEFORE.test(before) || VOC_AFTER.test(after)) out.push("voc");
      else out.push("plain");
    }
  }
  return out;
}

/** The ONE present houseguest the previous reply shows speaking (a name next to a speech verb, with a quoted line). Undefined when none or several. */
export function lastSpeakerOf(previousReply: string | undefined, present: readonly AddressPerson[]): AddressPerson | undefined {
  const t = fold(String(previousReply ?? "")).slice(-2000);
  if (!t || !/["“”]/.test(t)) return undefined;
  const found = present.filter((p) => formsOf(p.name).some((f) =>
    new RegExp("(?<![\\w'])" + esc(f) + "(?:\\s+\\w+ly)?\\s+" + SPEECH_VERB + "\\b").test(t) ||
    new RegExp("[,.?!][\"”]\\s*(?:,\\s*)?" + esc(f) + "(?:\\s+\\w+ly)?\\s+" + SPEECH_VERB + "\\b").test(t)));
  return found.length === 1 ? found[0] : undefined;
}

export function resolvePlayerAddress(inp: AddressInput): PlayerAddress {
  const t = fold(String(inp.text ?? "")).replace(/\s+/g, " ").trim().slice(0, 600);
  const present = inp.present;
  const presentIds = new Set(present.map((p) => p.id));
  const house = inp.house ?? present;
  const pool = [...present, ...house.filter((h) => !presentIds.has(h.id))];
  if (!t) return { kind: "none", to: [], about: [] };
  const voc: AddressPerson[] = [];
  const about: AddressPerson[] = [];
  const plain: AddressPerson[] = [];
  for (const p of pool) {
    const s = slotsOf(t, p);
    if (!s.length) continue;
    if (s.includes("voc") && presentIds.has(p.id)) voc.push(p);
    else if (s.includes("about")) about.push(p);
    else if (presentIds.has(p.id)) plain.push(p);
    else about.push(p); // named but not here: can only be talked about
  }
  const notTo = (to: AddressPerson[]): AddressPerson[] => about.filter((a) => !to.some((x) => x.id === a.id));
  if (PAIR.test(t)) {
    const two = voc.length === 2 ? voc : plain.length === 2 && voc.length === 0 ? plain : present.length === 2 ? [...present] : [];
    return { kind: "group", to: two, about: notTo(two), via: "pair" };
  }
  if (voc.length >= 2) return { kind: "group", to: voc, about: notTo(voc), via: "names" };
  if (voc.length === 1) return { kind: "one", to: voc, about: notTo(voc), via: "name" };
  if (WHOLE_ROOM.test(t)) return { kind: "room", to: [], about, via: undefined };
  if (plain.length >= 2) return { kind: "group", to: plain, about: notTo(plain), via: "names" };
  const direct = SECOND_PERSON.test(t) || /\?/.test(t);
  if (plain.length === 1 && direct) return { kind: "one", to: plain, about: notTo(plain), via: "name" };
  // Nobody named as the one spoken to: an unambiguous "you" of a two-person exchange.
  if (direct) {
    const pt = inp.privateTalkWith && presentIds.has(inp.privateTalkWith.id) ? inp.privateTalkWith : undefined;
    const subjects = new Set(about.map((a) => a.id));
    const cand = pt ? { p: pt, via: "private-talk" as const }
      : present.length === 1 ? { p: present[0]!, via: "only-one" as const }
      : (() => { const ls = lastSpeakerOf(inp.previousReply, present); return ls ? { p: ls, via: "last-speaker" as const } : undefined; })();
    if (cand && !subjects.has(cand.p.id)) return { kind: "one", to: [cand.p], about: notTo([cand.p]), via: cand.via };
  }
  return { kind: "none", to: [], about };
}
