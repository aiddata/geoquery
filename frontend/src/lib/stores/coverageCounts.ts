import type { CoverageQuery } from '#lib/api.js';
import { coverageKey } from '#lib/utils/selectionSize.js';

// How many datasets cover a selection, as the map and Customize pages find
// out, so the request panel can show it on other steps (Review) without
// asking again. Kept for the session, by the selection counted.

const counts = new Map<string, number>();

export function rememberCoverage(query: CoverageQuery | null, count: number): void {
	if (query) counts.set(coverageKey(query), count);
}

export function knownCoverage(query: CoverageQuery | null): number | undefined {
	return query ? counts.get(coverageKey(query)) : undefined;
}
