import { derived, readable } from 'svelte/store';
import { browser } from '$app/env';
import { fetchConfig } from '#lib/api.js';
import { auth } from '#lib/stores/auth.js';
import { customBoundary } from '#lib/stores/customBoundary.js';
import { selection, selectionFcIds } from '#lib/stores/selection.js';
import { selectionFeatureCount } from '#lib/utils/selectionSize.js';

// From /api/config/; null while loading, throughout SSR, or if config failed.
const configuredLimit = readable<number | null>(null, (set) => {
	if (!browser) return;
	fetchConfig()
		.then((config) => set(config.request_max_features ?? null))
		.catch(() => set(null));
});

/**
 * The most features this user's request may hold across several boundary sets
 * (backend/accounts/limits.py): one whole set is always allowed, and an account
 * with the large-requests permission has no limit. null when there is no limit to
 * show, including while config loads or if it failed: the server checks anyway.
 */
export const requestFeatureLimit = derived([auth, configuredLimit], ([$auth, $limit]) => {
	const exempt = $auth.status === 'authenticated' && $auth.user.can_submit_large_requests === true;
	return exempt ? null : $limit;
});

export interface RequestSize {
	/**
	 * Features in the selection: from its boundary sets' stored counts, known
	 * as soon as they're picked; otherwise once its feature list has resolved
	 * (0 before).
	 */
	features: number;
	/** Boundary sets in the selection. */
	sets: number;
	/** This user's limit, or null for none (see requestFeatureLimit). */
	limit: number | null;
	/**
	 * Over the limit: more features than allowed, from more than one boundary set.
	 * The same rule the server applies (backend/analytics/services.py,
	 * check_request_size); a custom upload has its own limit instead.
	 */
	over: boolean;
}

/** The current selection measured against this user's request size limit. */
export const requestSize = derived(
	[requestFeatureLimit, selection, selectionFcIds, customBoundary],
	([$limit, $selection, $fcIds, $custom]): RequestSize => {
		// Not known for a selection saved before sets had counts (GEO-222): the
		// server still checks the size when the request is submitted
		const features = selectionFeatureCount($selection) ?? 0;
		const sets = $fcIds.length;
		const custom = $custom.saved && $custom.active;
		return {
			features,
			sets,
			limit: $limit,
			over: !custom && $limit !== null && features > $limit && sets > 1
		};
	}
);
