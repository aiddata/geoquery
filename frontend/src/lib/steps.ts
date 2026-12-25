/**
 * The request steps (Select Boundaries, Customize Datasets, Explore your data,
 * whose views are the explore hub, Review & Submit and Map & Visualize) are
 * one page, /app, not a URL each. The open step lives in
 * shallow history state (page.state.step), so Back and Forward move between
 * steps without leaving the app, and in sessionStorage, so a refresh or a
 * return from another page (Account, a request) reopens the step you were on.
 *
 * Every move between steps goes through goToStep. Moving from step to step
 * animates (layout.css, "Step transitions"): the panel's sections resize in
 * place, and the main area fades the next step in over the last, or the last
 * out over the previous. Browsers without view transitions just switch.
 */
import { tick } from 'svelte';
import { goto, pushState, replaceState } from '$app/navigation';
import { page } from '$app/state';
import type { Step } from './stores/ui.js';

export const APP_PATH = '/app';
export const STEPS: readonly Step[] = ['map', 'search', 'explore', 'review', 'visualize'];
const STORAGE_KEY = 'geoquery-step';

const isStep = (v: unknown): v is Step => STEPS.includes(v as Step);

function storage(): Storage | null {
	try {
		return window.sessionStorage;
	} catch {
		return null;
	}
}

/** The step this tab was last on, or the map. */
export function rememberedStep(): Step {
	const saved = storage()?.getItem(STORAGE_KEY);
	return isStep(saved) ? saved : 'map';
}

export function rememberStep(step: Step): void {
	storage()?.setItem(STORAGE_KEY, step);
}

/** The open step, from this history entry's state. */
export function stepOf(state: App.PageState): Step {
	return isStep(state.step) ? state.step : 'map';
}

interface StepOptions {
	/** Customize opens with this dataset selected (Review's Edit options). */
	dataset?: string;
	/** Replace this history entry rather than adding one, as a redirect does. */
	replace?: boolean;
	/** Visualize opens on its charts (Explore's Chart it). */
	vizView?: 'map' | 'charts';
}

/** Open a request step, from anywhere in the site. */
export async function goToStep(step: Step, { dataset, replace = false, vizView }: StepOptions = {}): Promise<void> {
	const state: App.PageState = { step, ...(dataset && { dataset }), ...(vizView && { vizView }) };
	rememberStep(step);

	// From another page (or a share link's /app/<id>), a real navigation
	if (page.url.pathname !== APP_PATH) {
		await goto(APP_PATH, { state, replaceState: replace });
		return;
	}

	const apply = () => (replace ? replaceState : pushState)('', state);
	const from = STEPS.indexOf(stepOf(page.state));
	const to = STEPS.indexOf(step);
	if (from === to || typeof document === 'undefined' || !document.startViewTransition) {
		apply();
		return;
	}
	const root = document.documentElement;
	root.dataset.stepDirection = to > from ? 'forward' : 'back';
	const transition = document.startViewTransition(async () => {
		apply();
		await tick();
	});
	transition.finished.finally(() => delete root.dataset.stepDirection);
}
