import { writable } from 'svelte/store';
import type { SelectionLayer } from '#lib/api.js';
import type { ChartCard } from '#lib/components/viz/chartTypes.js';

/**
 * Map & Visualize's settings, saved with a share link made there (GEO-215):
 * the recipe's optional `view` (backend/analytics/recipe.py checks its shape).
 * Opening the link applies whatever still fits the request as the viewer sees
 * it; anything that doesn't (a dataset since dropped, a period gone) falls back
 * to the page's defaults.
 */
export interface VisualizeView {
	tab: 'map' | 'charts';
	/** The mapped dataset */
	mapped: LayerRef | null;
	/** Datasets ticked to show in the hover popup */
	hover: LayerRef[];
	/** Each dataset's measure and period, by their keys */
	choices: { layer: LayerRef; measure: string; period: string }[];
	palette: string | null;
	method: 'quantile' | 'equal' | 'jenks' | null;
	/** The charts tab's charts; null when it was never opened (its defaults) */
	charts: ChartCard[] | null;
	camera: Camera | null;
}

/**
 * A layer named by what it is, not where it sits, since a dataset can be
 * dropped by the time a link is opened: its dataset, its feature version (or
 * null), and which of the layers with both it is, from 0.
 */
export interface LayerRef {
	dataset: string;
	version: string | null;
	n: number;
}

export interface Camera {
	center: [number, number];
	zoom: number;
	bearing: number;
	pitch: number;
}

/** Each layer's ref, by layer key. */
export function layerRefs(layers: SelectionLayer[]): Map<string, LayerRef> {
	const seen = new Map<string, number>();
	const refs = new Map<string, LayerRef>();
	for (const layer of layers) {
		const id = `${layer.dataset}\u0000${layer.version ?? ''}`;
		const n = seen.get(id) ?? 0;
		seen.set(id, n + 1);
		refs.set(layer.key, { dataset: layer.dataset, version: layer.version ?? null, n });
	}
	return refs;
}

/** The key of the layer a ref names, or null when there's no such layer now. */
export function layerKeyOf(refs: Map<string, LayerRef>, ref: LayerRef | null | undefined): string | null {
	if (!ref) return null;
	for (const [key, r] of refs) {
		if (r.dataset === ref.dataset && r.version === (ref.version ?? null) && r.n === ref.n) return key;
	}
	return null;
}

const isObject = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v);

function parseRef(v: unknown): LayerRef | null {
	if (!isObject(v) || typeof v.dataset !== 'string') return null;
	const version = typeof v.version === 'string' ? v.version : null;
	const n = Number.isInteger(v.n) && (v.n as number) >= 0 ? (v.n as number) : 0;
	return { dataset: v.dataset, version, n };
}

/** A stored view, checked: null if it isn't one; parts that aren't well formed are left out. */
export function parseView(value: unknown): VisualizeView | null {
	if (!isObject(value)) return null;
	const list = (v: unknown) => (Array.isArray(v) ? v : []);
	const camera = isObject(value.camera) &&
		Array.isArray(value.camera.center) &&
		value.camera.center.length === 2 &&
		value.camera.center.every((n) => typeof n === 'number') &&
		typeof value.camera.zoom === 'number'
		? {
				center: value.camera.center as [number, number],
				zoom: value.camera.zoom,
				bearing: typeof value.camera.bearing === 'number' ? value.camera.bearing : 0,
				pitch: typeof value.camera.pitch === 'number' ? value.camera.pitch : 0
			}
		: null;
	return {
		tab: value.tab === 'charts' ? 'charts' : 'map',
		mapped: parseRef(value.mapped),
		hover: list(value.hover).map(parseRef).filter((r): r is LayerRef => !!r),
		choices: list(value.choices).flatMap((c) => {
			const layer = isObject(c) ? parseRef(c.layer) : null;
			return layer && typeof c.measure === 'string' && typeof c.period === 'string'
				? [{ layer, measure: c.measure, period: c.period }]
				: [];
		}),
		palette: typeof value.palette === 'string' ? value.palette : null,
		method: value.method === 'quantile' || value.method === 'equal' || value.method === 'jenks' ? value.method : null,
		charts: Array.isArray(value.charts)
			? value.charts.filter((c): c is ChartCard => isObject(c) && typeof c.type === 'string')
			: null,
		camera
	};
}

/** A view from a link, for Map & Visualize to apply when it opens; it takes it once. */
export const pendingView = writable<VisualizeView | null>(null);

/** What Map & Visualize shows now, for Copy share link; null when it isn't open. */
export const liveView = writable<VisualizeView | null>(null);
