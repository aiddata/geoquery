import { writable } from 'svelte/store';
import type { RequestDataset } from '../api.js';

/**
 * The request last submitted from the Review & Submit step (GEO-204). The
 * selection and cart are kept after a submit, so the user can visualize them
 * or change them and submit another request; while they still describe the
 * request just sent, the step says it was submitted and won't submit it again.
 *
 * Kept with the rest of the working request (lib/stores/tabState.ts), so a
 * refresh doesn't make the same request submittable again.
 */
export interface SubmittedRequestState {
	id: string;
	email: string;
	warnings: string[];
	contents: RequestContents;
}

/**
 * What makes two requests the same one: their boundaries and their data. The
 * request name and email don't count.
 *
 * key covers what can be compared by value, built from what a share recipe
 * keeps (lib/recipe.ts) -- the boundary sets and any features picked within
 * one, not the resolved feature list, which is fetched after a refresh. A
 * custom boundary's features can be large, so they're compared by reference:
 * the customBoundary store replaces the array whenever they change.
 */
export interface RequestContents {
	key: string;
	customFeatures: unknown;
}

export interface RequestContentsInput {
	datasets: RequestDataset[];
	/** The boundary sets selected. */
	fcIds: readonly number[];
	/** Features picked within a single boundary set; empty means the whole set. */
	featureIds: readonly number[];
	custom?: {
		features: unknown;
		operations: unknown;
		fileName: string;
		featureCount: number;
	} | null;
}

/** 32-bit FNV-1a, a short key over what may be a long list of feature ids. */
function hash(text: string): number {
	let h = 0x811c9dc5;
	for (let i = 0; i < text.length; i++) {
		h ^= text.charCodeAt(i);
		h = Math.imul(h, 0x01000193);
	}
	return h >>> 0;
}

const sorted = (ids: readonly number[]) => [...ids].sort((a, b) => a - b);

export function requestContents({ datasets, fcIds, featureIds, custom }: RequestContentsInput): RequestContents {
	// The order things were picked in doesn't change what's extracted
	const features = sorted(featureIds);
	const boundaries = custom
		? { custom: { operations: custom.operations, fileName: custom.fileName, featureCount: custom.featureCount } }
		: { fcIds: sorted(fcIds), features: features.length, featureHash: hash(features.join(',')) };
	return {
		key: JSON.stringify({ datasets, boundaries }),
		customFeatures: custom ? custom.features : null
	};
}

export function sameContents(a: RequestContents, b: RequestContents): boolean {
	return a.key === b.key && a.customFeatures === b.customFeatures;
}

export const submittedRequest = writable<SubmittedRequestState | null>(null);
