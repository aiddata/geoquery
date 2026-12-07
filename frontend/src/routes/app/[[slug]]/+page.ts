// The open step comes from this tab's sessionStorage (lib/steps.ts), which the
// server can't see: rendered there, the map would show first and then be
// swapped for the step the tab was on. The home page at / is what's indexed.
export const ssr = false;
