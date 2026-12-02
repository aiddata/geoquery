import { writable } from "svelte/store";

export type Step = "map" | "search" | "review" | "visualize";

export const currentStep = writable<Step>("map");
