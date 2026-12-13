import type { CoverageQuery } from '#lib/api.js';
import type { ActiveSelection } from '#lib/stores/selection.js';

/**
 * How many features a selection holds, from its boundary sets' stored counts
 * (GEO-222), so it can be measured against the request size limit as soon as
 * boundaries are picked, without listing their features first. A single set
 * with features clicked on the map holds just those. null when a set's count
 * isn't known (a selection saved before counts were sent): the caller falls
 * back to the resolved feature list.
 *
 * Every ingest gives each boundary set its own features, so no feature is in
 * two sets and the sum is the number of distinct features the server counts.
 */
export function selectionFeatureCount(sel: ActiveSelection): number | null {
	if (!sel) return 0;
	if (sel.mode === 'single') {
		return sel.featureIds.length > 0 ? sel.featureIds.length : (sel.fc.feature_count ?? null);
	}
	let total = 0;
	for (const fc of sel.fcs) {
		if (fc.feature_count === null || fc.feature_count === undefined) return null;
		total += fc.feature_count;
	}
	return total;
}

/**
 * What to check a selection's dataset coverage for (GEO-224): its boundary
 * sets, plus the clicked features when only some of one set are selected.
 * null when nothing is selected.
 */
export function coverageQuery(fcIds: number[], featureIds: number[] = []): CoverageQuery | null {
	if (fcIds.length === 0) return null;
	return fcIds.length === 1 && featureIds.length > 0 ? { fcIds, featureIds } : { fcIds };
}

/** The coverage query for a stored selection. */
export function selectionCoverageQuery(sel: ActiveSelection): CoverageQuery | null {
	if (!sel) return null;
	return sel.mode === 'single' ? coverageQuery([sel.fc.id], sel.featureIds) : coverageQuery(sel.fcs.map((fc) => fc.id));
}

/** Identifies a coverage query: equal queries, equal keys; '' for none. */
export function coverageKey(query: CoverageQuery | null): string {
	if (!query) return '';
	return `${query.fcIds.join(',')}|${query.featureIds ? query.featureIds.join(',') : '*'}`;
}
