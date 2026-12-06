/**
 * ORW-1464: structural equality for JSON-safe values (plain objects, arrays, strings, numbers, booleans, null), with an early exit. Order-sensitive on object keys, exactly like comparing the two
 * `JSON.stringify` strings, so it never disagrees with that compare for values a snapshot clone produces (no undefined, no NaN). A value holding an undefined property, a NaN or a Date reads as NOT equal
 * (never wrongly equal), so a caller that reuses a previous copy on `true` only ever does so when the copy really is the same JSON. `skipTop`, when given, names top-level keys left out of both sides.
 */
export function sameJson(x: unknown, y: unknown, skipTop?: ReadonlySet<string>): boolean {
  if (x === y) return true;
  if (typeof x !== "object" || typeof y !== "object" || x === null || y === null) return false;
  if (Array.isArray(x) !== Array.isArray(y)) return false;
  if (Array.isArray(x)) {
    const ya = y as unknown[];
    if (x.length !== ya.length) return false;
    for (let i = 0; i < x.length; i++) if (!sameJson(x[i], ya[i], undefined)) return false;
    return true;
  }
  const xo = x as Record<string, unknown>;
  const yo = y as Record<string, unknown>;
  const xk = skipTop ? Object.keys(xo).filter((k) => !skipTop.has(k)) : Object.keys(xo);
  const yk = skipTop ? Object.keys(yo).filter((k) => !skipTop.has(k)) : Object.keys(yo);
  if (xk.length !== yk.length) return false;
  for (let i = 0; i < xk.length; i++) {
    const k = xk[i]!;
    if (k !== yk[i] || !sameJson(xo[k], yo[k], undefined)) return false;
  }
  return true;
}
