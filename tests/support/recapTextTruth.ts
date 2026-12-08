/**
 * ORW-760 / ORW-1559: the words of a day-in-review line, checked against the record. Written from the record's side (it never calls the digest builder): each line must be a sentence the cited events support for the
 * player, so a reading of a relationship, a partner who only heard, or a name the events do not carry is an offender. A kind this does not know is an offender too, until its truth rule is written here.
 */
import { PLAYER } from "../../src/domain/ids";

type Ev = { id: string; type?: string; hidden: boolean; initiator: string; witnessSet: readonly string[]; sceneParties?: readonly string[]; content: string };
type Line = { kind: string; text: string; eventCursor: string[] };

const andList = (n: string[]): string => (n.length > 1 ? `${n.slice(0, -1).join(", ")} and ${n[n.length - 1]}` : n[0]!);

export function untrueRecapLines(digest: readonly Line[], events: readonly Ev[], nameOf: (id: string) => string): string[] {
  const byId = new Map(events.map((e) => [e.id, e]));
  const me = nameOf(PLAYER);
  const asYou = (t: string): string => (t.startsWith(`${me} `) ? `You ${t.slice(me.length + 1)}` : t);
  const cut = (t: string): string => t.trim().slice(0, 200);
  const talk = (e: Ev): string | undefined => {
    const people = e.sceneParties ?? e.witnessSet;
    const others = people.filter((p) => p !== PLAYER).map(nameOf);
    if (e.type !== "conversation" || others.length === 0) return undefined;
    const who = others.length <= 3 ? andList(others) : `a group of ${others.length} houseguests`;
    if (!people.includes(PLAYER)) return `You were there when ${who} talked`;
    if (e.initiator === PLAYER) return `You talked with ${who}`;
    return others.length === 1 ? `${who} came to talk with you` : `You were there when ${who} talked`;
  };
  const supported = (d: Line): boolean => {
    const src = d.eventCursor.map((id) => byId.get(id));
    if (src.some((e) => !e || e.hidden || !e.witnessSet.includes(PLAYER))) return false;
    const evs = src as Ev[];
    if (d.kind === "bed" && evs.length === 0) return /^You settled in for the night in [^.]+$/.test(d.text);
    if (evs.length === 0) return false;
    switch (d.kind) {
      case "talk": return evs.every((e) => talk(e) === d.text);
      case "arrival": return evs.length === 1 && evs[0]!.type === "premiere-entrance" && d.text === (evs[0]!.content === `${me} arrives` ? "You walked into the house" : cut(evs[0]!.content));
      case "toast": {
        if (evs.some((e) => e.type !== "toast-speech")) return false;
        const names = [...new Set(evs.map((e) => /^(.*) gives a toast$/.exec(e.content)?.[1]).filter((n): n is string => !!n && n !== me))];
        const host = evs.some((e) => e.content === "The host opens the toast");
        return d.text === `The champagne toast: ${host ? "the host opened it, " : ""}${names.length ? `toasts from ${andList(names)}` : "the house raised a glass"}`;
      }
      case "bed": return evs.every((e) => e.type === "bed-claim" && d.text === cut(asYou(e.content)));
      case "alliance": return evs.every((e) => (e.type === "alliance" || !!e.type?.startsWith("alliance-")) && d.text === cut(asYou(e.content)));
      case "house": return evs.every((e) => e.type === "house-event" && d.text === cut(asYou(e.content)));
      case "overheard": return evs.every((e) => e.type === "overheard" && d.text === cut(e.content));
      case "deal": case "betrayal": return evs.every((e) => d.text === e.content);
      // ORW-1559: a competition round keeps who went out and how many remain; the engine's colour after it is left off.
      case "ceremony": return evs.every((e) => d.text === e.content || (e.content.startsWith(d.text) && /\b(?:is|are) out; \d+ remains?\.$/.test(d.text)));
      default: return false;
    }
  };
  return digest.filter((d) => !supported(d)).map((d) => `${d.kind}: ${d.text}`);
}
