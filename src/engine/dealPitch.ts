/**
 * ORW-1291 (TC-3.3): a turn the reading call says had no deal pitch carries no `dealConsent` in the narration view. Pure and presentation-only: the engine's consent roll is untouched, and a view with no
 * label comes back as the SAME object.
 */
export function withoutDealConsent<V extends { presentKnowledge?: ReadonlyArray<{ dealConsent?: unknown }> }>(view: V): V {
  const pk = view.presentKnowledge;
  if (!pk || !pk.some((e) => e.dealConsent !== undefined)) return view;
  return { ...view, presentKnowledge: pk.map((e) => { const { dealConsent: _d, ...rest } = e; return rest; }) };
}
