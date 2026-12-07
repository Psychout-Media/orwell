/**
 * ORW-1437: a houseguest born abroad who came to the US at 13 or older is given a name from their birth country.
 *
 * ORW-508 deals every given name from the SSA US-birth table by birth decade (worldNames.ts). That ignores where a person was
 * born: someone born in India who came at 25 got a name typical of US-born people of their decade, while their surname already
 * followed their heritage. Here, after the era names are dealt, such a houseguest's given name is re-drawn from their birth
 * country's popular given names, by sex, unique in the cast.
 *
 * Source: sigpwned/popular-names-by-country-dataset v1.2 (CC0-1.0, compiled from Wikipedia's lists of most popular given names),
 * reduced by `scripts/orw1437-build-birth-country-names.py` to `world/birth-country-names.json`. CAVEAT: these are names of RECENT
 * births (mostly 2010 to 2022), not names by birth decade; they are still of the right country and language. A birth place the file
 * does not cover (`uncovered`), or a houseguest presented as neither a man nor a woman, keeps the SSA name. Someone who came before
 * 13 keeps the SSA name too: they grew up in the US. Public and Vault-free (a name); no mechanic reads it.
 */
import type { RandomnessSource } from "../../ports/RandomnessSource";
import type { AvoidSets } from "../../domain/recentSeasons";
import type { BornAbroad } from "../characterFactory";
import table from "./world/birth-country-names.json";

/** The youngest arrival age that takes a birth-country name (a teen or adult arrival). */
export const BIRTH_COUNTRY_NAME_MIN_ARRIVAL = 13;

const COUNTRIES = table.countries as unknown as Record<string, { F: string[]; M: string[] }>;

/** The birth country's names for this sex, or undefined when this person keeps the SSA name. */
export function birthCountryNameList(born: BornAbroad | undefined, gender: string | undefined): readonly string[] | undefined {
  if (!born || born.arrivedAge < BIRTH_COUNTRY_NAME_MIN_ARRIVAL) return undefined;
  const sex = gender === "woman" ? "F" : gender === "man" ? "M" : undefined;
  if (!sex) return undefined;
  const list = COUNTRIES[born.place]?.[sex];
  return list && list.length ? list : undefined;
}

/** True when the given name is in the person's birth-country list (the ratchet's measure). */
export function hasBirthCountryName(givenName: string, born: BornAbroad | undefined, gender: string | undefined): boolean {
  return birthCountryNameList(born, gender)?.includes(givenName) ?? false;
}

/**
 * Draw a birth-country given name not in `used` (and, where possible, not a recent season's), weighted toward the top of the
 * list (rank r weighs 1/(r+1)). Undefined when this person keeps the SSA name or every name of the list is taken.
 */
export function drawBirthCountryName(rng: RandomnessSource, born: BornAbroad | undefined, gender: string | undefined, used: ReadonlySet<string>, avoid?: AvoidSets): string | undefined {
  const list = birthCountryNameList(born, gender);
  if (!list) return undefined;
  const recent = new Set([...(avoid?.names ?? [])].map((n: string) => n.split(" ")[0]!.toLowerCase()));
  const lower = new Set([...used].map((u) => u.toLowerCase()));
  for (const pool of [list.filter((n) => !lower.has(n.toLowerCase()) && !recent.has(n.toLowerCase())), list.filter((n) => !lower.has(n.toLowerCase()))]) {
    if (!pool.length) continue;
    const w = pool.map((n) => 1 / (list.indexOf(n) + 1));
    let r = rng.next() * w.reduce((a, b) => a + b, 0);
    for (let i = 0; i < pool.length; i++) { r -= w[i]!; if (r < 0) return pool[i]; }
    return pool[pool.length - 1];
  }
  return undefined;
}
