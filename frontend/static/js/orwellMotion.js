// ORW-1414: the one place that decides how a script-driven scroll moves. CSS motion honours
// prefers-reduced-motion by media query; scrollIntoView / scrollTo do not, so every caller asks here.
// Classic scripts and the sign-in page use window.orwellScrollBehavior.

export function prefersReducedMotion() {
  try {
    return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  } catch (_) {
    return false;
  }
}

// Read at each call, so changing the setting mid-session takes effect at once.
export function scrollBehavior() {
  return prefersReducedMotion() ? 'auto' : 'smooth';
}

if (typeof window !== 'undefined') window.orwellScrollBehavior = scrollBehavior;
