import { derived } from 'svelte/store';
import { features } from './features.js';
import { cartCount } from './cart.js';
import { customBoundary } from './customBoundary.js';
import { selection } from './selection.js';

/**
 * The visualize step can open: boundaries chosen and a dataset in the cart,
 * as Review & Submit needs. A custom upload can't be mapped before it's
 * submitted, since nothing has been computed for its features.
 */
export const canVisualize = derived(
	[selection, cartCount, customBoundary],
	([$selection, $cartCount, $customBoundary]) =>
		!$customBoundary.active && !!$selection && $cartCount > 0
);

/**
 * TEMPORARY: the visualize step is open to everyone, not only beta testers,
 * while it's tried out. The rest of /viz stays in beta. Set to false to put
 * the step back behind the beta (and SELECTION_OPEN_TO_ALL in
 * backend/visualize/views.py with it).
 */
const OPEN_TO_ALL = true;

/** The visualize step is offered to this visitor */
export const visualizeStepOffered = derived(
	features,
	($features) => OPEN_TO_ALL || $features.has('visualize')
);
