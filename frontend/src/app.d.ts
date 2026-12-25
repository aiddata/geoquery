// See https://svelte.dev/docs/kit/types#app.d.ts
// for information about these interfaces
declare global {
	namespace App {
		// interface Error {}
		// interface Locals {}
		// interface PageData {}
		interface PageState {
			/** A request step's detail view is open on a narrow screen (lib/stepDetail.ts) */
			detail?: boolean;
			/** The open request step on /app (lib/steps.ts) */
			step?: import('./lib/stores/ui.js').Step;
			/** Customize opens this dataset (Review's Edit options) */
			dataset?: string;
			/** Visualize opens on its charts rather than its map (Explore's Chart it) */
			vizView?: 'map' | 'charts';
		}
		// interface Platform {}
	}

	interface Window {
		dataLayer: unknown[];
		gtag: (...args: unknown[]) => void;
	}
}

export {};
