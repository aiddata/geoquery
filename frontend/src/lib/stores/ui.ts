import { writable } from "svelte/store";

/**
 * The request steps' views. Step 3, Explore your data (GEO-205), has three:
 * explore, its landing view, and review and visualize, opened from it.
 */
export type Step = "map" | "search" | "explore" | "review" | "visualize";

/** The views of step 3, Explore your data */
export const EXPLORE_VIEWS: readonly Step[] = ["explore", "review", "visualize"];
export const isExploreView = (step: Step) => EXPLORE_VIEWS.includes(step);

export const currentStep = writable<Step>("map");
