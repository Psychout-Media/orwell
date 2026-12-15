/**
 * ORW-873: a span of in-game time in plain words, for the narrator. The ONE helper every engine-told duration goes through (the hang-out's elapsed time, a nap's length).
 * Long spans come out in hours ("two and a half hours", "an hour and a half", "eight hours"); short ones keep minutes ("45 minutes", "30 minutes"). A playtest reply said
 * "half an hour" for a 150-minute wait when the narrator was handed "150 in-game minutes"; told in hour words first, the span is hard to shrink. Pure.
 */
const HOUR_WORDS = ["", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"];

function hoursWord(h: number): string {
  return HOUR_WORDS[h] ?? String(h);
}

/** `minutes` in plain words, rounded to the nearest 5 minutes (at least 1 minute). */
export function spanWords(minutes: number): string {
  const raw = Number.isFinite(minutes) ? Math.max(0, minutes) : 0;
  const mins = Math.max(1, Math.round(raw / 5) * 5);
  if (mins < 60) return mins === 1 ? "1 minute" : `${mins} minutes`;
  const h = Math.floor(mins / 60);
  const rest = mins % 60;
  if (h === 1) return rest === 0 ? "an hour" : rest === 30 ? "an hour and a half" : `an hour and ${rest} minutes`;
  if (rest === 0) return `${hoursWord(h)} hours`;
  if (rest === 30) return `${hoursWord(h)} and a half hours`;
  return `${hoursWord(h)} hours and ${rest} minutes`;
}
