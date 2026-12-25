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

/** The visualize step is offered to this visitor (beta) */
export const visualizeStepOffered = derived(features, ($features) => $features.has('visualize'));
